"""Length-weighted line agreement against fixed, independently audited references.

For each category, polylines are clipped to valid regions minus ignore regions.
Each surviving segment is sampled at the midpoints of equal-length bins no longer
than ``sample_step_mm``. Samples are tested against *segments*, not other samples.
Precision/recall therefore represent matched predicted/reference line length.

Categories have equal weight in the macro score. Missing categories and extra
geometry within an evaluated category count; IDs never affect matching. Geometry
outside the explicitly evaluated categories/regions is reported as outside scope.
"""

from __future__ import annotations

import math

from .geometry import EPS, dot, norm, sub, vector, view_frame


def _polygons(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list of polygons")
    result = []
    for polygon in value:
        if not isinstance(polygon, (list, tuple)) or len(polygon) < 3:
            raise ValueError(f"{label} polygons require at least three points")
        points = [vector(p, 2, label) for p in polygon]
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
        if abs(area) <= EPS:
            raise ValueError(f"{label} polygon has zero area")
        result.append(points)
    return result


def _polylines(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    result = []
    for line in value:
        if not isinstance(line, dict) or not isinstance(line.get("category"), str) or not line["category"]:
            raise ValueError(f"{label} polyline requires a category")
        points = line.get("points_mm")
        if not isinstance(points, (list, tuple)) or len(points) < 2:
            raise ValueError(f"{label} polyline requires at least two points_mm")
        points = [vector(p, 2, f"{label}.points_mm") for p in points]
        closed = line.get("closed", False)
        if not isinstance(closed, bool):
            raise ValueError(f"{label}.closed must be boolean")
        if closed and len(points) < 3:
            raise ValueError(f"{label} closed polyline requires at least three points")
        result.append((line["category"], points, closed))
    return result


def _settings(view):
    e = view.get("evaluation")
    if not isinstance(e, dict):
        raise ValueError("view.evaluation is required")
    categories = e.get("categories")
    if (not isinstance(categories, list) or not categories
            or any(not isinstance(c, str) or not c for c in categories)
            or len(set(categories)) != len(categories)):
        raise ValueError("evaluation.categories must contain distinct nonempty strings")
    valid = _polygons(e.get("valid_polygons_mm"), "evaluation.valid_polygons_mm")
    if not valid:
        raise ValueError("at least one explicit valid polygon is required")
    ignore = _polygons(e.get("ignore_polygons_mm", []), "evaluation.ignore_polygons_mm")
    tolerance, step = e.get("tolerance_mm"), e.get("sample_step_mm")
    for number, name in ((tolerance, "tolerance_mm"), (step, "sample_step_mm")):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or number <= 0:
            raise ValueError(f"evaluation.{name} must be finite and positive")
    return categories, valid, ignore, float(tolerance), float(step)


def validate_view(view: dict) -> None:
    """Validate projection frame, annotation geometry and evaluation support."""
    view_frame(view)
    categories, valid, ignore, _, _ = _settings(view)
    annotations = _polylines(view.get("annotations"), "annotations")
    if any(category not in categories for category, _, _ in annotations):
        raise ValueError("all reference annotation categories must be in evaluation.categories")
    if not any(_segments(points, closed) for _, points, closed in annotations):
        raise ValueError("view requires nonempty reference linework before masking")


def _cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _point_segment_distance(point, a, b):
    ab = sub(b, a)
    length2 = dot(ab, ab)
    if length2 <= EPS * EPS:
        return norm(sub(point, a))
    t = min(1.0, max(0.0, dot(sub(point, a), ab) / length2))
    return norm(sub(point, tuple(x + t * d for x, d in zip(a, ab))))


def _inside(point, polygon):
    # Boundary belongs to the polygon. Thus valid boundaries count, and ignore
    # boundaries do not. Midpoint sampling avoids double-counting shared corners.
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if _point_segment_distance(point, a, b) <= EPS:
            return True
        if (a[1] > point[1]) != (b[1] > point[1]):
            x = a[0] + (point[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > point[0]:
                inside = not inside
    return inside


def _segments(points, closed):
    pairs = list(zip(points, points[1:]))
    if closed:
        pairs.append((points[-1], points[0]))
    return [(a, b) for a, b in pairs if norm(sub(a, b)) > EPS]


def _clip_segment(a, b, valid, ignore):
    """Exactly split a segment at polygon edges, then retain supported intervals."""
    direction = sub(b, a)
    length2 = dot(direction, direction)
    if length2 <= EPS * EPS:
        return []
    ts = [0.0, 1.0]
    for polygon in (*valid, *ignore):
        for c, d in zip(polygon, polygon[1:] + polygon[:1]):
            edge = sub(d, c)
            den = _cross2(direction, edge)
            ca = sub(c, a)
            if abs(den) > EPS:
                t, s = _cross2(ca, edge) / den, _cross2(ca, direction) / den
                if -EPS <= t <= 1 + EPS and -EPS <= s <= 1 + EPS:
                    ts.append(min(1.0, max(0.0, t)))
            elif abs(_cross2(ca, direction)) <= EPS:
                # Collinear boundary: include its endpoints as breakpoints too.
                for p in (c, d):
                    t = dot(sub(p, a), direction) / length2
                    if 0 < t < 1:
                        ts.append(t)
    ts = sorted(set(ts))
    result = []
    for lo, hi in zip(ts, ts[1:]):
        if hi - lo <= EPS:
            continue
        midpoint = tuple(x + (lo + hi) / 2 * dx for x, dx in zip(a, direction))
        if any(_inside(midpoint, p) for p in valid) and not any(_inside(midpoint, p) for p in ignore):
            result.append((tuple(x + lo * dx for x, dx in zip(a, direction)),
                           tuple(x + hi * dx for x, dx in zip(a, direction))))
    return result


def _clipped(lines, categories, valid, ignore):
    out = {c: [] for c in categories}
    excluded_categories = set()
    total, clipped_total = 0.0, 0.0
    for category, points, closed in lines:
        if category not in out:
            excluded_categories.add(category)
            continue
        for a, b in _segments(points, closed):
            total += norm(sub(b, a))
            clipped = _clip_segment(a, b, valid, ignore)
            out[category].extend(clipped)
            clipped_total += sum(norm(sub(y, x)) for x, y in clipped)
    # Exact duplicate lines should not inflate coverage, including duplicate
    # intersections when the cutting plane passes through mesh vertices/edges.
    for category in out:
        unique = {}
        for a, b in out[category]:
            key = tuple(sorted((a, b)))
            unique[key] = (a, b)
        out[category] = list(unique.values())
    return out, {"declared_category_length_mm": total,
                 "outside_support_length_mm": max(0.0, total - clipped_total),
                 "out_of_scope_categories": sorted(excluded_categories)}


def _samples(segments, step):
    result = []
    for a, b in segments:
        length = norm(sub(b, a))
        n = max(1, math.ceil(length / step))
        weight = length / n
        for i in range(n):
            t = (i + 0.5) / n
            result.append((tuple(x + t * (y - x) for x, y in zip(a, b)), weight))
    return result


def _distances(samples, target):
    if not samples or not target:
        return []
    return [(min(_point_segment_distance(p, a, b) for a, b in target), weight)
            for p, weight in samples]


def _weighted_mean(distances):
    return sum(d * w for d, w in distances) / sum(w for _, w in distances)


def _weighted_percentile(distances, quantile):
    target = quantile * sum(w for _, w in distances)
    weight = 0.0
    for distance, w in sorted(distances):
        weight += w
        if weight >= target:
            return distance
    return distances[-1][0]


def eval_view(view: dict, predicted_polylines: list[dict]) -> dict:
    """Evaluate linework in fixed view coordinates; missing predictions score zero.

    Scores are in [0, 1]. Distances are mm and ``None`` when one side is empty,
    rather than pretending an undefined distance is zero. The symmetric mean is
    the mean of the two directed length-weighted means. Symmetric P95 is the
    larger directed length-weighted 95th percentile (HD95 convention).

    The macro F1 includes categories with false positives and no reference. An
    empty-on-both-sides category is explicitly undefined and excluded from macro.
    """
    validate_view(view)
    categories, valid, ignore, tolerance, step = _settings(view)
    refs, ref_scope = _clipped(_polylines(view["annotations"], "annotations"), categories, valid, ignore)
    preds, pred_scope = _clipped(_polylines(predicted_polylines, "prediction"), categories, valid, ignore)
    scorable = any(refs.values())
    results = {}
    for category in categories:
        ref, pred = refs[category], preds[category]
        rs, ps = _samples(ref, step), _samples(pred, step)
        rd, pd = _distances(rs, pred), _distances(ps, ref)
        rl, pl = sum(w for _, w in rs), sum(w for _, w in ps)
        rm = sum(w for d, w in rd if d <= tolerance + EPS)
        pm = sum(w for d, w in pd if d <= tolerance + EPS)
        precision = (pm / pl if pl else (0.0 if rl else None)) if scorable else None
        recall = rm / rl if rl and scorable else None
        f1 = None if not scorable or (not rl and not pl) else (
            2 * precision * recall / (precision + recall) if precision and recall else 0.0)
        results[category] = {
            "reference_samples": len(rs), "prediction_samples": len(ps),
            "matched_reference_samples": sum(d <= tolerance + EPS for d, _ in rd),
            "matched_prediction_samples": sum(d <= tolerance + EPS for d, _ in pd),
            "reference_length_mm": rl, "prediction_length_mm": pl,
            "matched_reference_length_mm": rm, "matched_prediction_length_mm": pm,
            "precision": precision, "recall": recall, "f1": f1,
            "symmetric_mean_distance_mm": (_weighted_mean(rd) + _weighted_mean(pd)) / 2 if rd and pd else None,
            "symmetric_p95_distance_mm": max(_weighted_percentile(rd, .95), _weighted_percentile(pd, .95)) if rd and pd else None,
            "distance_defined": bool(rd and pd),
        }
    active = [r for r in results.values() if r["f1"] is not None]
    # Empty-reference categories containing predictions count as zero recall in
    # macro aggregation, but per-category recall stays explicitly undefined.
    macro = {k: sum(r[k] or 0.0 for r in active) / len(active) if active else None
             for k in ("precision", "recall", "f1")}
    return {"view_id": view.get("id"), "type": view.get("type"),
            "status": "scored" if scorable else "unscorable_no_reference_in_support",
            "tolerance_mm": tolerance, "sample_step_mm": step,
            "macro": macro, "categories": results,
            "evaluated_categories": len(active), "declared_categories": len(categories),
            "reference_scope": ref_scope, "prediction_scope": pred_scope,
            "alignment": "fixed_annotation_frame_no_candidate_fitting"}
