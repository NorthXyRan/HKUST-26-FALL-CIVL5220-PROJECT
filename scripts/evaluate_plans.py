#!/usr/bin/env python3
"""Offline evaluation of Text2MBL programs and registered plan PDFs.

Examples:
  evaluate_plans.py mbl --reference gold.json --predicted model.json --out runs/demo
  evaluate_plans.py benchmark --reference test.json --predicted predictions.json --out runs/benchmark
  evaluate_plans.py pdf --reference source.pdf --predicted plan.pdf --out runs/pdf
  evaluate_plans.py mbl --reference gold.json --predicted model.json --source-pdf source.pdf
                        --frame frame.json --out runs/demo

The last form reconstructs schematic vector plans. frame.json must contain
{"origin_pt": [x, y], "points_per_mm": scale}, in displayed PDF points measured
from the bottom-left. Use the source drawing's calibration for both programs.
The PDF ink scores measure visible marks, so source detail outside the MBL
schema affects the score. Supply independently prepared, registered references
with --structure-pdf (wall lines with the same stroke weight as the
reconstruction) and --footprint-pdf (filled floor regions on white) to also
measure wall-line and floor-area agreement. The reference PDFs may come from
semantic BIM layers or a source-only trace and must use the original PDF frame.
The benchmark mode joins JSON records by id and pools code match counts and 2D
box areas across cases. It reports IoU both over name-matched boxes and over all
boxes, including missing or extra components.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.constraints import apply_omissions, derive, norm, verify
from framework.dsl import parse_program
from framework.dsl.ast import ListLit, Ref, UVLit
from framework.sim import simulate, snapshot_items


def read_program(path: Path) -> tuple[str, list[dict], str]:
    if path.suffix.lower() == ".json":
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or not isinstance(record.get("code"), str):
            raise ValueError(f"{path} must contain one record with a code string")
        extras = record.get("extras") or {}
        return record["code"], extras.get("omitted") or [], str(record.get("id", path.stem))
    return path.read_text(encoding="utf-8"), [], path.stem


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def prf(reference_count, prediction_count, true_positive):
    return {
        "reference_count": reference_count,
        "prediction_count": prediction_count,
        "matches": true_positive,
        "precision": fraction(true_positive, prediction_count) if reference_count or prediction_count else None,
        "recall": fraction(true_positive, reference_count) if reference_count or prediction_count else None,
        "f1": fraction(2 * true_positive, reference_count + prediction_count),
    }


def match_prf(expected, actual):
    return code_prf(expected.total(), actual.total(), (expected & actual).total())


def code_prf(reference_count, prediction_count, matches):
    result = prf(reference_count, prediction_count, matches)
    # A nonempty comparison with no detections or no targets has zero agreement.
    if result["f1"] is not None:
        result["precision"] = result["precision"] or 0.0
        result["recall"] = result["recall"] or 0.0
    return result


def identity_map(snapshot):
    return {obj.var: (kind, norm(obj.name))
            for kind, objects in (("Module", snapshot.modules), ("Unit", snapshot.units),
                                  ("Room", snapshot.rooms))
            for obj in objects}


def code_items(program, snapshot):
    """Canonical calls and argument facts, with variable spelling removed."""
    identities = identity_map(snapshot)

    def value(v):
        if isinstance(v, Ref):
            return ("ref", identities.get(v.name, ("unresolved", v.name)))
        if isinstance(v, UVLit):
            return ("uv", round(v.x, 6), round(v.y, 6))
        if isinstance(v, ListLit):
            return ("list", v.elem_type, tuple(value(item) for item in v.items))
        if isinstance(v, bool):
            return ("bool", v)
        if isinstance(v, (int, float)):
            return ("number", round(v, 6))
        if isinstance(v, str):
            return ("str", norm(v))
        return ("null",)

    instances, arguments = Counter(), Counter()
    for statement in program.stmts:
        if statement.index_of is not None:
            # Index assignments name existing geometry and do not add an action.
            continue
        params = {name: value(v) for name, v in statement.args.items()}
        owner = identities.get(statement.var)
        if owner is None:
            owner = tuple((key, params[key]) for key in ("module", "room", "modules", "direction")
                          if key in params)
        instances[(statement.sig, owner, tuple(sorted(params.items())))] += 1
        for arg, item in params.items():
            arguments[(statement.sig, owner, arg, item)] += 1
    return instances, arguments


def box_overlap(first, second):
    x, y, length, width = first
    a, b, other_length, other_width = second
    return (max(0, min(x + length, a + other_length) - max(x, a))
            * max(0, min(y + width, b + other_width) - max(y, b)))


def box_scores(reference, predicted, threshold):
    groups = [defaultdict(list), defaultdict(list)]
    for rows, group in zip((reference, predicted), groups):
        for name, *coords in rows:
            group[norm(name)].append(tuple(coords))
    area = sum(row[3] * row[4] for rows in (reference, predicted) for row in rows)
    intersection = matched_union = matched_iou_sum = 0.0
    matches = paired = 0
    center_errors = []
    for name in groups[0].keys() & groups[1].keys():
        ref, pred = (group[name] for group in groups)
        candidates = []
        for i, rect in enumerate(ref):
            for j, other in enumerate(pred):
                overlap = box_overlap(rect, other)
                union = rect[2] * rect[3] + other[2] * other[3] - overlap
                candidates.append((overlap / union, overlap, i, j, union))
        used_ref, used_pred = set(), set()
        for iou, overlap, i, j, pair_union in sorted(candidates, reverse=True):
            if i in used_ref or j in used_pred:
                continue
            used_ref.add(i)
            used_pred.add(j)
            intersection += overlap
            matched_union += pair_union
            matched_iou_sum += iou
            paired += 1
            matches += iou >= threshold
            x, y, length, width = ref[i]
            a, b, other_length, other_width = pred[j]
            center_errors.append(math.hypot(x + length/2 - a - other_length/2,
                                             y + width/2 - b - other_width/2))
    score = prf(len(reference), len(predicted), matches)
    union = area - intersection
    score.update(iou=fraction(intersection, union), intersection_mm2=intersection, union_mm2=union,
                 matched_iou=fraction(intersection, matched_union), matched_union_mm2=matched_union,
                 matched_iou_sum=matched_iou_sum,
                 name_matched=paired, mean_center_error_mm=fraction(sum(center_errors), paired),
                 iou_match_threshold=threshold)
    if score["f1"] is not None:
        score["precision"] = score["precision"] or 0.0
        score["recall"] = score["recall"] or 0.0
    return score


def opening_scores(reference, predicted, tolerance):
    aliases = [identity_map(snapshot) for snapshot in (reference, predicted)]
    pairs = []
    for i, ref in enumerate(reference.openings):
        for j, pred in enumerate(predicted.openings):
            if (ref.kind, ref.side, aliases[0][ref.host]) != (pred.kind, pred.side, aliases[1][pred.host]):
                continue
            center = math.dist(ref.center, pred.center)
            width = abs(ref.width - pred.width)
            if center <= tolerance and width <= tolerance:
                pairs.append((center, width, i, j))
    matched_ref, matched_pred, center_errors, width_errors = set(), set(), [], []
    for center, width, i, j in sorted(pairs):
        if i not in matched_ref and j not in matched_pred:
            matched_ref.add(i)
            matched_pred.add(j)
            center_errors.append(center)
            width_errors.append(width)
    score = prf(len(reference.openings), len(predicted.openings), len(center_errors))
    score.update(tolerance_mm=tolerance,
                 mean_center_error_mm=fraction(sum(center_errors), len(center_errors)),
                 mean_width_error_mm=fraction(sum(width_errors), len(width_errors)))
    if score["f1"] is not None:
        score["precision"] = score["precision"] or 0.0
        score["recall"] = score["recall"] or 0.0
    return score


def evaluate_mbl(reference_path, predicted_path, iou_threshold, opening_tolerance):
    return evaluate_programs(read_program(reference_path), read_program(predicted_path),
                             iou_threshold, opening_tolerance)


def evaluate_programs(reference_record, predicted_record, iou_threshold, opening_tolerance):
    ref_code, omitted, ref_id = reference_record
    pred_code, _, pred_id = predicted_record
    ref_program, ref_issues = parse_program(ref_code)
    pred_program, pred_issues = parse_program(pred_code)
    reference, predicted = simulate(ref_program), simulate(pred_program)
    if ref_issues or not reference.ok or not reference.modules:
        raise ValueError(f"Reference {ref_id} must contain executable Text2MBL module geometry")

    ref_instances, ref_args = code_items(ref_program, reference)
    pred_instances, pred_args = code_items(pred_program, predicted)
    # Undecodable candidate statements count as unmatched instances.
    for issue in pred_issues:
        pred_instances[("parse_error", issue.line, issue.source)] += 1

    ref_items, pred_items = snapshot_items(reference), snapshot_items(predicted)
    boxes = {kind.lower(): box_scores(ref_items[kind], pred_items[kind], iou_threshold) for kind in ref_items}
    overall_iou = fraction(sum(s["intersection_mm2"] for s in boxes.values()),
                           sum(s["union_mm2"] for s in boxes.values()))
    matched_iou = fraction(sum(s["intersection_mm2"] for s in boxes.values()),
                           sum(s["matched_union_mm2"] for s in boxes.values()))

    full = derive(ref_program, reference)
    requested = apply_omissions(full, omitted)
    baseline = {r.cid for r in verify(reference, []).hard_failed}
    new_invalid = sorted({r.cid for r in verify(predicted, []).hard_failed} - baseline)
    clean = not pred_issues and predicted.ok and bool(predicted.modules)

    def requirement_score(constraints):
        passed = verify(predicted, constraints, wellformed=False).passed_ids()
        total = len(constraints)
        return {"matched": len(passed), "total": total, "rate": fraction(len(passed), total),
                "pass": clean and not new_invalid and len(passed) == total}

    result = {
        "reference_id": ref_id,
        "prediction_id": pred_id,
        "prediction_parse_pass": bool(pred_program.stmts) and not pred_issues,
        "prediction_simulation_pass": clean,
        "prediction_parse_issues": [asdict(i) for i in pred_issues],
        "prediction_simulator_diagnostics": [asdict(d) for d in predicted.diagnostics],
        "new_hard_wellformedness_failures": new_invalid,
        "reference_requirements": requirement_score(requested),
        "full_reference_requirements": requirement_score(full),
        "instance_f1": match_prf(ref_instances, pred_instances),
        "argument_f1": match_prf(ref_args, pred_args),
        "box_iou": overall_iou,
        "matched_box_iou": matched_iou,
        "boxes_by_category": boxes,
        "openings": opening_scores(reference, predicted, opening_tolerance),
        "metrics_scope": "Exact canonical Text2MBL calls and arguments, and simulated 2D geometry. "
                         "These are offline results. Invalid statements produce partial geometry scores.",
    }
    return result, reference, predicted


def read_benchmark_records(path):
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"{path} must contain a JSON array of records")
    by_id = {}
    for index, record in enumerate(records, 1):
        if (not isinstance(record, dict) or not isinstance(record.get("id"), str)
                or not record["id"].strip() or not isinstance(record.get("code"), str)):
            raise ValueError(f"{path} record {index} needs a nonempty string id and a code string")
        ident = record["id"]
        if ident in by_id:
            raise ValueError(f"Duplicate id {ident!r} in {path}")
        extras = record.get("extras")
        if extras is not None and not isinstance(extras, dict):
            raise ValueError(f"{path} record {ident!r} has invalid extras")
        by_id[ident] = record["code"], (extras or {}).get("omitted") or [], ident
    return by_id


def summarize_boxes(boxes):
    intersection = sum(box["intersection_mm2"] for box in boxes)
    matched = sum(box["matched_union_mm2"] for box in boxes)
    total = sum(box["union_mm2"] for box in boxes)
    return {
        "matched_iou": fraction(intersection, matched),
        "coverage_aware_iou": fraction(intersection, total),
        "matched_components": sum(box["name_matched"] for box in boxes),
        "reference_components": sum(box["reference_count"] for box in boxes),
        "predicted_components": sum(box["prediction_count"] for box in boxes),
    }


def evaluate_benchmark(reference_path, predicted_path, iou_threshold, opening_tolerance):
    reference = read_benchmark_records(reference_path)
    predicted = read_benchmark_records(predicted_path)
    if not reference:
        raise ValueError("The benchmark reference must contain at least one record")
    unknown = predicted.keys() - reference.keys()
    if unknown:
        raise ValueError(f"Predictions have ids absent from the reference: {', '.join(sorted(unknown))}")
    rows = [evaluate_programs(record, predicted.get(ident, ("", [], ident)),
                              iou_threshold, opening_tolerance)[0]
            for ident, record in reference.items()]
    counts = ("reference_count", "prediction_count", "matches")
    code_scores = {metric: code_prf(*(sum(row[metric][count] for row in rows) for count in counts))
                   for metric in ("instance_f1", "argument_f1")}
    geometry = {category: summarize_boxes([row["boxes_by_category"][category] for row in rows])
                for category in ("module", "unit", "room")}
    geometry["overall"] = summarize_boxes([box for row in rows for box in row["boxes_by_category"].values()])
    return {
        "cases": len(rows),
        "missing_prediction_ids": sorted(reference.keys() - predicted.keys()),
        "parse_rate": sum(row["prediction_parse_pass"] for row in rows) / len(rows),
        "simulation_rate": sum(row["prediction_simulation_pass"] for row in rows) / len(rows),
        "full_requirement_pass_rate": sum(row["full_reference_requirements"]["pass"] for row in rows) / len(rows),
        **code_scores,
        "component_boxes": geometry,
        "metrics_scope": ("Offline simulation with canonical code F1, pooled over the test set. "
                          "Matched IoU follows Text2MBL's shared-component convention. "
                          "Coverage-aware IoU includes the area of missing and extra boxes. "
                          "Component names are normalized and paired one-to-one."),
        "per_case": rows,
    }


def pdf_page(path: Path, page_number: int, dpi: float | None = None):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(path) as doc:
        if not 1 <= page_number <= len(doc):
            raise ValueError(f"{path} has no page {page_number}")
        with closing(doc[page_number - 1]) as page:
            size = page.get_size()
            if dpi is None:
                return size, None
            if math.prod(size) * (dpi / 72)**2 > 30_000_000:
                raise ValueError("Raster would exceed 30 million pixels. Lower --dpi.")
            with closing(page.render(scale=dpi/72)) as bitmap:
                return size, bitmap.to_pil().convert("L").copy()


def expand_mask(mask, radius):
    """Boolean square dilation, with the same border behavior as a max filter."""
    along_axis = mask
    for axis in (0, 1):
        view = along_axis.swapaxes(axis, 0)
        target = min(radius, view.shape[0] - 1)
        expanded = 0
        while expanded < target:
            step = min(expanded + 1, target - expanded)
            result = view.copy()
            result[step:] |= view[:-step]
            result[:-step] |= view[step:]
            expanded += step
            view = result
        along_axis = view.swapaxes(0, axis)
    return along_axis


def score_pdfs(reference, predicted, reference_page, predicted_page, dpi, threshold,
               tolerance_pt, overlay, *, scope="ink"):
    import numpy as np
    from PIL import Image

    size_ref, original = pdf_page(reference, reference_page, dpi)
    size_pred, rendered = pdf_page(predicted, predicted_page, dpi)
    if original.size != rendered.size or not all(abs(a-b) < .01 for a,b in zip(size_ref, size_pred)):
        raise ValueError("The selected PDF pages must have matching sizes and use the same drawing frame")
    ref, pred = [np.asarray(page) < threshold for page in (original, rendered)]
    ref_n, pred_n = [int(np.count_nonzero(mask)) for mask in (ref, pred)]
    if not ref_n:
        raise ValueError("Reference page has no ink below the chosen threshold")
    exact_n = int(np.count_nonzero(ref & pred))
    exact = prf(ref_n, pred_n, exact_n)
    exact["precision"] = exact["precision"] or 0.0
    iou = exact_n / (ref_n + pred_n - exact_n)
    if overlay:
        pixels = np.full((*ref.shape, 3), 255, dtype=np.uint8)
        pixels[ref] = (214, 70, 60)
        pixels[pred] = (36, 102, 203)
        pixels[ref & pred] = (35, 44, 53)
        Image.fromarray(pixels).save(overlay)
    result = {"reference_pdf": str(reference), "predicted_pdf": str(predicted),
              "reference_page": reference_page, "predicted_page": predicted_page,
              "dpi": dpi, "ink_threshold": threshold, "page_size_pt": size_ref,
              "overlay": str(overlay) if overlay else None}
    if scope == "footprint":
        return {**result, "area_overlap": exact, "area_iou": iou,
                "metrics_scope": "Exact raster overlap of filled floor areas. "
                                 "The reference mask must follow the source floor extents and voids."}

    tolerance_pixels = tolerance_pt * dpi / 72
    if not math.isfinite(tolerance_pixels) or tolerance_pixels < 0:
        raise ValueError("Ink matching tolerance must be finite and nonnegative")
    radius = round(tolerance_pixels)
    pred_hits = int(np.count_nonzero(pred & expand_mask(ref, radius)))
    ref_hits = int(np.count_nonzero(ref & expand_mask(pred, radius)))
    precision, recall = fraction(pred_hits, pred_n) or 0.0, ref_hits/ref_n
    tolerant = {"precision": precision, "recall": recall,
                "f1": fraction(2*precision*recall, precision+recall) or 0.0,
                "radius_pixels": radius, "effective_tolerance_pt": radius * 72 / dpi,
                "neighbourhood": "square"}
    if scope == "structure":
        description = ("Source wall linework compared with schematic boundaries. "
                       "F1 allows a position tolerance. Ink IoU is exact. "
                       "Furniture, fixtures and annotations are excluded by the source wall reference.")
    else:
        description = ("Whole-page raster ink, including all source strokes and fills below threshold. "
                       "Both PDFs must already share scale and position. No fitted alignment.")
    return {**result, "exact_ink": exact, "ink_iou": iou, "tolerant_ink": tolerant,
            "metrics_scope": description}


def drawing_transform(frame):
    ox, oy = frame["origin_pt"]
    scale = frame["points_per_mm"]
    if not math.isfinite(scale) or scale <= 0 or not all(math.isfinite(x) for x in (ox, oy)):
        raise ValueError("Frame requires finite origin_pt and positive points_per_mm")
    return ox, oy, scale


def write_plan(snapshot, output, size, frame, layers):
    ox, oy, scale = drawing_transform(frame)
    stream = ["0 G", "0.45 w"]
    openings = defaultdict(list)
    for opening in snapshot.openings:
        openings[(opening.host, opening.side)].append((opening.start, opening.end))

    def line(a, b):
        ax, ay = a
        bx, by = b
        stream.append(f"{ox+ax*scale:.6f} {oy+ay*scale:.6f} m {ox+bx*scale:.6f} {oy+by*scale:.6f} l S")

    for group in layers:
        objects = snapshot.live_modules() if group == "modules" else getattr(snapshot, group)
        for obj in objects:
            for side in ("north", "south", "east", "west"):
                fixed, lo, hi = obj.rect.side(side)
                intervals = sorted(openings[(obj.var, side)]) + [(hi, hi)]
                cursor = lo
                for start, end in intervals:
                    stop = min(hi, start)
                    if stop > cursor:
                        if side in ("north", "south"):
                            line((cursor, fixed), (stop, fixed))
                        else:
                            line((fixed, cursor), (fixed, stop))
                    cursor = max(cursor, end)
                    if cursor >= hi:
                        break

    write_drawing(output, size, stream, "Schematic Text2MBL plan")


def write_footprint(snapshot, output, size, frame):
    ox, oy, scale = drawing_transform(frame)
    stream = ["0 g"]
    for module in snapshot.live_modules():
        rect = module.rect
        stream.append(f"{ox + rect.x * scale:.6f} {oy + rect.y * scale:.6f} "
                      f"{rect.length * scale:.6f} {rect.width * scale:.6f} re")
    if len(stream) > 1:
        stream.append("f")
    write_drawing(output, size, stream, "Text2MBL module footprint")


def write_drawing(output, size, stream, title):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=size[0], height=size[1])
    content = DecodedStreamObject()
    content.set_data(("\n".join(stream) + "\n").encode("ascii"))
    page.replace_contents(content)
    writer.add_metadata({"/Title": title})
    with output.open("wb") as handle:
        writer.write(handle)


def add_raster_options(parser):
    parser.add_argument("--dpi", type=float, default=216)
    parser.add_argument("--ink-threshold", type=int, default=210, help="Gray values below this count as ink")
    parser.add_argument("--tolerance-pt", type=float, default=.75, help="Ink matching tolerance in PDF points")
    parser.add_argument("--page", type=int, default=1, help="One-based reference PDF page")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    mbl = modes.add_parser("mbl", help="Compare two Text2MBL JSON objects or text programs")
    benchmark = modes.add_parser("benchmark", help="Score two Text2MBL JSON arrays by record id")
    pdf = modes.add_parser("pdf", help="Compare two already registered PDF pages")
    for mode in (mbl, benchmark, pdf):
        mode.add_argument("--reference", type=Path, required=True)
        mode.add_argument("--predicted", type=Path, required=True)
        mode.add_argument("--out", type=Path, required=True, help="Directory for metrics and any visual outputs")
    for mode in (mbl, pdf):
        add_raster_options(mode)
    mbl.add_argument("--source-pdf", type=Path, help="Optional source PDF for schematic reconstruction comparison")
    mbl.add_argument("--frame", type=Path, help="JSON containing origin_pt and points_per_mm in the source PDF frame")
    mbl.add_argument("--layers", nargs="+", choices=["modules", "rooms", "units"], default=["modules", "rooms"])
    mbl.add_argument("--structure-pdf", type=Path,
                     help="Registered wall-line reference PDF. Use 0.45 pt black strokes on white")
    mbl.add_argument("--footprint-pdf", type=Path,
                     help="Registered black filled floor-footprint PDF on white, including voids")
    mbl.add_argument("--geometry-page", type=int, default=1,
                     help="One-based page of the structure and footprint references")
    mbl.add_argument("--structure-tolerance-mm", type=float, default=150,
                     help="Model-space tolerance for wall-line F1 (default: 150 mm)")
    for mode in (mbl, benchmark):
        mode.add_argument("--box-iou-threshold", type=float, default=.5)
        mode.add_argument("--opening-tolerance-mm", type=float, default=50)
    pdf.add_argument("--predicted-page", type=int, help="Defaults to the reference page number")
    args = parser.parse_args()
    if args.mode in ("mbl", "pdf"):
        if not math.isfinite(args.dpi) or not 36 <= args.dpi <= 600:
            parser.error("--dpi must be between 36 and 600")
        if (not math.isfinite(args.tolerance_pt) or not 0 <= args.tolerance_pt <= 6
                or not 1 <= args.ink_threshold <= 255):
            parser.error("Choose ink threshold 1–255 and tolerance 0–6 PDF points")
        raster = (args.dpi, args.ink_threshold, args.tolerance_pt)
    if args.mode in ("mbl", "benchmark"):
        if not 0 < args.box_iou_threshold <= 1 or not math.isfinite(args.opening_tolerance_mm) or args.opening_tolerance_mm < 0:
            parser.error("Choose a box IoU threshold in (0, 1] and a nonnegative opening tolerance")
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        if args.mode == "pdf":
            result = score_pdfs(args.reference, args.predicted, args.page, args.predicted_page if args.predicted_page is not None else args.page,
                                *raster, args.out / "overlay.png")
        elif args.mode == "benchmark":
            result = evaluate_benchmark(args.reference, args.predicted, args.box_iou_threshold,
                                        args.opening_tolerance_mm)
        else:
            if (args.source_pdf is None) != (args.frame is None):
                raise ValueError("--source-pdf and --frame must be supplied together")
            if (args.structure_pdf or args.footprint_pdf) and not args.source_pdf:
                raise ValueError("Geometry references require --source-pdf and --frame")
            if not math.isfinite(args.structure_tolerance_mm) or args.structure_tolerance_mm < 0:
                raise ValueError("Choose a finite nonnegative structure tolerance in millimetres")
            result, reference, prediction = evaluate_mbl(args.reference, args.predicted, args.box_iou_threshold,
                                                         args.opening_tolerance_mm)
            if args.source_pdf:
                frame = json.loads(args.frame.read_text(encoding="utf-8"))
                source_hash = hashlib.sha256(args.source_pdf.read_bytes()).hexdigest()
                if frame.get("source_pdf_sha256") not in (None, source_hash):
                    raise ValueError("The supplied calibration belongs to a different source PDF")
                result["source_pdf_sha256"] = source_hash
                size, _ = pdf_page(args.source_pdf, args.page)
                ref_plan = args.out / "reference_schematic.pdf"
                pred_plan = args.out / "reconstructed.pdf"
                for snap, file in [(reference, ref_plan), (prediction, pred_plan)]:
                    write_plan(snap, file, size, frame, args.layers)
                result["pdf_frame"] = frame
                result["drawn_layers"] = args.layers
                comparisons = [
                    ("source_to_reference_schematic", args.source_pdf, ref_plan, args.page),
                    ("source_to_prediction", args.source_pdf, pred_plan, args.page),
                    ("schematic_to_prediction", ref_plan, pred_plan, 1),
                ]
                result["pdf_comparisons"] = {
                    label: score_pdfs(ref, pred, page, 1, *raster, args.out / f"{label}.png")
                    for label, ref, pred, page in comparisons
                }
                if args.structure_pdf:
                    tolerance = args.structure_tolerance_mm * frame["points_per_mm"]
                    structure = score_pdfs(
                        args.structure_pdf, pred_plan, args.geometry_page, 1, args.dpi,
                        args.ink_threshold, tolerance, args.out / "structure_overlay.png", scope="structure",
                    )
                    structure["requested_tolerance_mm"] = args.structure_tolerance_mm
                    structure["effective_tolerance_mm"] = (
                        structure["tolerant_ink"]["effective_tolerance_pt"] / frame["points_per_mm"]
                    )
                    result["pdf_comparisons"]["source_structure_to_prediction"] = structure
                if args.footprint_pdf:
                    footprint_plan = args.out / "reconstructed_footprint.pdf"
                    write_footprint(prediction, footprint_plan, size, frame)
                    result["pdf_comparisons"]["source_footprint_to_prediction"] = score_pdfs(
                        args.footprint_pdf, footprint_plan, args.geometry_page, 1, args.dpi,
                        args.ink_threshold, None, args.out / "footprint_overlay.png", scope="footprint",
                    )
    except (OSError, ImportError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Evaluation failed: {exc}\n")
    path = args.out / "metrics.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
