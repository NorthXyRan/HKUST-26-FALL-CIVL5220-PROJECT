"""Behavioral checks for fixed-frame mesh-to-drawing evaluation.

The expected 2D rectangles below are hand specified, independently of the mesh
projector. These are synthetic metric fixtures, not an agent benchmark or a
claim that the draft PDF annotations have been reviewed.
"""

from copy import deepcopy
import math

import pytest

from framework.reprojection import eval_view, project_scene, validate_view
from scripts.evaluate_reprojection import evaluate as evaluate_dataset


def box_scene(width=1000, depth=2000, height=3000, offset=(0, 0, 0)):
    x, y, z = offset
    vertices = [
        [x, y, z], [x + width, y, z],
        [x + width, y + depth, z], [x, y + depth, z],
        [x, y, z + height], [x + width, y, z + height],
        [x + width, y + depth, z + height], [x, y + depth, z + height],
    ]
    # Closed, consistently oriented triangles. Every rectangular face has an
    # internal diagonal, which must not appear in the projected outline.
    faces = [
        [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
        [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7],
    ]
    return {"units": "mm", "objects": [
        {"id": "box", "category": "envelope", "vertices": vertices, "faces": faces}
    ]}


def line(points, closed=False, category="envelope"):
    return {"category": category, "points_mm": points, "closed": closed}


def rectangle(width=1000, height=2000):
    return line([[0, 0], [width, 0], [width, height], [0, height]], closed=True)


def view(kind="plan", mode="outline", plane_offset=0):
    vertical = kind != "plan"
    height = 3000 if vertical else 2000
    return {
        "id": "fixture_" + kind, "type": kind,
        "frame": {"origin_mm": [0, 0, 0], "u": [1, 0, 0],
                  "v": [0, 0, 1] if vertical else [0, 1, 0],
                  "normal": [0, -1, 0] if vertical else [0, 0, 1]},
        "projection": {"mode": mode, "plane_offset_mm": plane_offset},
        "annotations": [dict(rectangle(height=height), id="hand_specified_outline")],
        "evaluation": {
            "categories": ["envelope"],
            "valid_polygons_mm": [[[-1000, -1000], [3000, -1000],
                                    [3000, 5000], [-1000, 5000]]],
            "ignore_polygons_mm": [], "tolerance_mm": 25, "sample_step_mm": 10,
        },
    }


def score(scene, annotation_view):
    return eval_view(annotation_view, project_scene(scene, annotation_view))


def assert_rectangle_edges(prediction, width, height):
    """Check the drawing boundary itself, not just a similarity score."""
    total_length = 0
    for polyline in prediction:
        points = polyline["points_mm"]
        pairs = list(zip(points, points[1:]))
        if polyline.get("closed"):
            pairs.append((points[-1], points[0]))
        for a, b in pairs:
            on_vertical = any(abs(a[0] - x) < 1e-7 and abs(b[0] - x) < 1e-7
                              for x in (0, width))
            on_horizontal = any(abs(a[1] - y) < 1e-7 and abs(b[1] - y) < 1e-7
                                for y in (0, height))
            assert on_vertical or on_horizontal, (a, b)
            assert all(-1e-7 <= p[0] <= width + 1e-7
                       and -1e-7 <= p[1] <= height + 1e-7 for p in (a, b))
            total_length += math.dist(a, b)
    assert total_length == pytest.approx(2 * (width + height))


def test_outline_discards_triangle_diagonals_and_hidden_box_edges():
    annotation_view = view()
    predicted = project_scene(box_scene(), annotation_view)
    assert_rectangle_edges(predicted, 1000, 2000)
    result = eval_view(annotation_view, predicted)
    assert result["status"] == "scored"
    assert result["macro"] == pytest.approx({"precision": 1, "recall": 1, "f1": 1})
    assert result["categories"]["envelope"]["symmetric_p95_distance_mm"] == pytest.approx(0)


@pytest.mark.parametrize("plane_offset", [0, 1500, 3000], ids=["bottom_face", "interior", "top_face"])
def test_section_at_known_plane_returns_only_cut_boundary(plane_offset):
    # At a coplanar face the face triangulation must still disappear, including
    # duplicate edge intersections contributed by neighbouring side triangles.
    annotation_view = view(mode="section", plane_offset=plane_offset)
    predicted = project_scene(box_scene(), annotation_view)
    assert_rectangle_edges(predicted, 1000, 2000)
    assert eval_view(annotation_view, predicted)["macro"]["f1"] == pytest.approx(1)


def test_empty_prediction_or_cut_outside_model_is_failure_not_perfect_match():
    annotation_view = view()
    for predicted in ([], project_scene({"units": "mm", "objects": []}, annotation_view)):
        result = eval_view(annotation_view, predicted)
        assert result["macro"] == {"precision": 0, "recall": 0, "f1": 0}
        details = result["categories"]["envelope"]
        assert details["prediction_length_mm"] == 0
        assert details["reference_length_mm"] == pytest.approx(6000)
        assert details["distance_defined"] is False
        assert details["symmetric_mean_distance_mm"] is None
    outside_view = view(mode="section", plane_offset=4000)
    assert score(box_scene(), outside_view)["macro"]["f1"] == 0


@pytest.mark.parametrize("scene", [
    box_scene(width=1200, depth=2400),
    box_scene(offset=(250, 250, 0)),
], ids=["wrong_scale", "wrong_translation"])
def test_candidate_cannot_recalibrate_scale_or_translation_to_reference(scene):
    annotation_view = view()
    original_view = deepcopy(annotation_view)
    result = score(scene, annotation_view)
    assert result["macro"]["f1"] < 0.8
    assert result["alignment"] == "fixed_annotation_frame_no_candidate_fitting"
    assert annotation_view == original_view


def test_height_error_is_invisible_in_plan_but_visible_in_elevation():
    correct, too_tall = box_scene(), box_scene(height=4000)
    plan, elevation = view(), view("elevation")
    assert score(correct, plan)["macro"]["f1"] == pytest.approx(1)
    assert score(too_tall, plan)["macro"]["f1"] == pytest.approx(1)
    assert score(correct, elevation)["macro"]["f1"] == pytest.approx(1)
    assert score(too_tall, elevation)["macro"]["f1"] < 0.85


def test_extra_geometry_inside_valid_region_reduces_precision():
    predicted = [rectangle(), line([[500, 100], [500, 1900]])]
    result = eval_view(view(), predicted)["macro"]
    assert result["recall"] == pytest.approx(1)
    assert result["precision"] < 0.8
    assert result["f1"] < 0.9


def test_missing_boundary_reduces_recall_despite_high_precision():
    # Omit the entire right side, retaining the other three independently
    # specified edges. Matching the surviving geometry is not completeness.
    predicted = [line([[1000, 0], [0, 0], [0, 2000], [1000, 2000]])]
    result = eval_view(view(), predicted)["macro"]
    assert result["precision"] == pytest.approx(1)
    assert result["recall"] < 0.75
    assert result["f1"] < 0.85


def test_ignore_region_excludes_clutter_without_hiding_missing_valid_edges():
    annotation_view = view()
    annotation_view["evaluation"]["ignore_polygons_mm"] = [
        [[450, 50], [550, 50], [550, 1950], [450, 1950]]
    ]
    clutter = line([[500, 100], [500, 1900]])
    correct = eval_view(annotation_view, [rectangle(), clutter])
    assert correct["macro"]["f1"] == pytest.approx(1)
    assert correct["prediction_scope"]["outside_support_length_mm"] == pytest.approx(1800)
    missing = eval_view(annotation_view, [clutter])
    assert missing["macro"]["recall"] == 0
    assert missing["macro"]["f1"] == 0


def test_all_reference_masked_is_unscorable_not_a_success():
    annotation_view = view()
    annotation_view["evaluation"]["ignore_polygons_mm"] = deepcopy(
        annotation_view["evaluation"]["valid_polygons_mm"]
    )
    result = eval_view(annotation_view, [rectangle()])
    assert result["status"] == "unscorable_no_reference_in_support"
    assert result["macro"] == {"precision": None, "recall": None, "f1": None}
    assert result["evaluated_categories"] == 0


def test_reversing_or_subdividing_the_same_linework_preserves_score():
    annotation_view = view()
    reversed_points = list(reversed(rectangle()["points_mm"]))
    subdivided = [line([[0, 0], [333, 0], [1000, 0], [1000, 711],
                       [1000, 2000], [123, 2000], [0, 2000], [0, 871]], closed=True)]
    for predicted in ([line(reversed_points, closed=True)], subdivided):
        result = eval_view(annotation_view, predicted)
        assert result["macro"]["f1"] == pytest.approx(1)
        assert result["categories"]["envelope"]["prediction_length_mm"] == pytest.approx(6000)


def test_wrong_semantic_category_cannot_match_reference_geometry():
    predicted = [dict(rectangle(), category="unassessed_decoration")]
    result = eval_view(view(), predicted)
    assert result["macro"]["f1"] == 0
    assert result["prediction_scope"]["out_of_scope_categories"] == ["unassessed_decoration"]


@pytest.mark.parametrize("problem", ["non_unit_axis", "missing_valid_region", "nonfinite_target"])
def test_invalid_frames_or_annotation_support_are_rejected(problem):
    annotation_view = view()
    if problem == "non_unit_axis":
        annotation_view["frame"]["u"] = [2, 0, 0]
    elif problem == "missing_valid_region":
        annotation_view["evaluation"]["valid_polygons_mm"] = []
    else:
        annotation_view["annotations"][0]["points_mm"][0][0] = float("nan")
    with pytest.raises(ValueError):
        validate_view(annotation_view)


def small_dataset_and_submission():
    """Two independent designs with unequal view counts test design weighting.

    No asset paths or dataset-validation helper are involved: these references
    are synthetic linework, not the real pilot's PDF images or annotations.
    """
    first_plan, first_elevation, second_plan = view(), view("elevation"), view()
    first_plan["id"] = "first_plan"
    first_elevation["id"] = "first_elevation"
    second_plan["id"] = "second_plan"
    dataset = {
        "schema_version": 1, "status": "synthetic_test_fixture",
        "cases": [
            {"id": "first", "views": [first_plan, first_elevation]},
            {"id": "second", "views": [second_plan]},
        ],
    }
    submission = {"cases": {
        case["id"]: {"views": {v["id"]: deepcopy(v["annotations"]) for v in case["views"]}}
        for case in dataset["cases"]
    }}
    return dataset, submission


def test_missing_entire_case_counts_as_zero_in_fixed_dataset_denominator():
    dataset, submission = small_dataset_and_submission()
    del submission["cases"]["second"]
    result = evaluate_dataset(dataset, submission)
    assert result["expected_cases"] == 2
    assert result["expected_views"] == result["scorable_views"] == 3
    assert result["input_complete"] is False
    assert result["missing_view_inputs"] == ["second_plan"]
    assert result["cases"][1]["views"][0]["input_missing"] is True
    assert result["cases"][1]["macro_f1"] == 0
    # Equal designs, not equal individual views: first=1, missing second=0.
    assert result["macro_f1"] == pytest.approx(0.5)


def test_missing_external_view_is_zero_and_is_not_skipped_from_case_average():
    dataset, submission = small_dataset_and_submission()
    del submission["cases"]["first"]["views"]["first_elevation"]
    result = evaluate_dataset(dataset, submission)
    assert result["expected_views"] == result["scorable_views"] == 3
    assert result["input_complete"] is False
    assert result["missing_view_inputs"] == ["first_elevation"]
    missing_view = result["cases"][0]["views"][1]
    assert missing_view["macro"] == {"precision": 0, "recall": 0, "f1": 0}
    assert missing_view["input_missing"] is True
    assert result["cases"][0]["macro_f1"] == pytest.approx(0.5)
    assert result["macro_f1"] == pytest.approx(0.75)


def test_unscorable_reference_prevents_dataset_score_despite_other_perfect_views():
    dataset, submission = small_dataset_and_submission()
    masked = dataset["cases"][0]["views"][1]
    masked["evaluation"]["ignore_polygons_mm"] = deepcopy(
        masked["evaluation"]["valid_polygons_mm"]
    )
    result = evaluate_dataset(dataset, submission)
    assert result["input_complete"] is True
    assert result["score_status"] == "incomplete_reference_support"
    assert result["expected_views"] == 3
    assert result["scorable_views"] == 2
    assert result["cases"][0]["macro_f1"] is None
    assert result["cases"][1]["macro_f1"] == pytest.approx(1)
    assert result["macro_f1"] is None


@pytest.mark.parametrize("unknown", ["case", "view"])
def test_unknown_submission_ids_are_rejected_instead_of_silently_ignored(unknown):
    dataset, submission = small_dataset_and_submission()
    if unknown == "case":
        submission["cases"]["typo_case"] = {"views": {}}
        message = "unknown prediction case IDs"
    else:
        submission["cases"]["first"]["views"]["typo_view"] = [rectangle()]
        message = "unknown view IDs"
    with pytest.raises(ValueError, match=message):
        evaluate_dataset(dataset, submission)
