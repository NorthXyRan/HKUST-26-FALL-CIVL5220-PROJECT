"""Source-to-program geometry checks, including API limitations and offline rebuilding."""

import copy
import json
from pathlib import Path

import pytest

from framework.dsl import parse_program
from framework.sim import simulate
from pipeline.text2mbl import ConversionError, convert_layout, make_records
from scripts.check_dataset import check


def box(ident, x, y, length, width, name=None, **extra):
    return {"id": ident, "name": name or ident,
            "rectangle": dict(x=x, y=y, length=length, width=width),
            "basis": "printed", "evidence": "Dimensioned source rectangle", **extra}


def opening(kind, side, offset, width, *, module_id=None, room_id=None, ident="o"):
    return dict(id=ident, name=ident, kind=kind, wall=side, offset_mm=offset, width_mm=width,
                module_id=module_id, room_id=room_id, basis="printed", evidence="Printed opening")


def layout(modules=None, rooms=None, openings=None):
    return dict(name="Flat", description="An extraction summary, not the generated design brief.",
                modules=modules or [box("m", 100, 200, 6000, 5000)], rooms=rooms or [],
                openings=openings or [], notes=[])


def execute(source, **kwargs):
    result = convert_layout(source, **kwargs)
    program, issues = parse_program(result.code)
    assert not issues
    snapshot = simulate(program)
    assert snapshot.ok
    return result, snapshot


@pytest.mark.parametrize("x,y,l,w,direction,alignment", [
    (1100, 5200, 4000, 2000, "north", "west"),
    (2100, 5200, 4000, 2000, "north", "east"),
    (-900, -1800, 4000, 2000, "south", "west"),
    (6100, 1200, 2000, 3000, "east", "south"),
    (-1900, 2200, 2000, 3000, "west", "north"),
])
def test_module_placement_preserves_source_and_explicit_alignment(x, y, l, w, direction, alignment):
    result, snap = execute(layout(modules=[box("m", 100, 200, 6000, 5000), box("b", x, y, l, w)]))
    assert snap.module("module_2").rect.x == x - 100
    assert snap.module("module_2").rect.y == y - 200
    assert f'direction: "{direction}"' in result.code and f'alignment: "{alignment}"' in result.code
    assert 'alignment: "none"' not in result.code


def test_module_order_is_resolved_and_gaps_are_not_snapped():
    source = layout(modules=[box("a", 0, 0, 3000, 3000), box("c", 6000, 0, 3000, 3000),
                             box("b", 3000, 0, 3000, 3000), box("gap", 10000, 0, 1000, 1000)])
    result, snap = execute(source)
    assert result.code.index("Module module_3") < result.code.index("Module module_2")
    assert snap.module("module_4").rect.x == 10000
    assert "new UV(10000, 0)" in result.code
    # A small gap must not disappear just because extraction uses a 10 mm tolerance.
    result, snap = execute(layout(modules=[box("a", 0, 0, 3000, 3000), box("b", 3005, 0, 3000, 3000)]))
    assert snap.module("module_2").rect.x == 3005 and "new UV(3005, 0)" in result.code


@pytest.mark.parametrize("x,y,l,w,signature", [
    (100, 200, 6000, 5000, "Room.module"),
    (100, 200, 6000, 1000, "Room.module_direction"),
    (100, 4200, 6000, 1000, "Room.module_direction"),
    (100, 200, 1000, 5000, "Room.module_direction"),
    (5100, 200, 1000, 5000, "Room.module_direction"),
    (100, 200, 1500, 1000, "Room.module_corner"),
    (4600, 4200, 1500, 1000, "Room.module_corner"),
    (2100, 200, 1500, 1000, "Room.module_corner"),
    (2100, 2200, 1500, 1000, "Room.central"),
])
def test_room_overloads_keep_the_source_rectangle(x, y, l, w, signature):
    source = layout(rooms=[box("r", x, y, l, w, module_id="m")])
    result, snap = execute(source)
    program, _ = parse_program(result.code)
    assert next(s.sig for s in program.stmts if s.var == "room_1") == signature
    assert snap.room("room_1").rect.x == x - 100
    assert snap.room("room_1").rect.y == y - 200


@pytest.mark.parametrize("side", ["north", "south", "east", "west"])
@pytest.mark.parametrize("is_room", [True, False])
@pytest.mark.parametrize("offset,width", [(0, 810), (300, 810), (1900, 900), (4190, 810)])
def test_all_door_sides_preserve_centres(side, is_room, offset, width):
    source = layout(modules=[box("m", 100, 200, 5000, 5000)],
                    rooms=[box("r", 100, 200, 5000, 5000, module_id="m")])
    source["openings"] = [opening("door", side, offset, width,
                                  room_id="r" if is_room else None, module_id=None if is_room else "m")]
    result, snap = execute(source)
    door = snap.openings[0]
    along = door.center[0] if side in ("north", "south") else door.center[1]
    assert along == pytest.approx(offset + width / 2)
    assert door.width == 810
    assert bool(result.extras["door_width_normalizations"]) == (width != 810)


def test_midpoint_and_short_wall_negative_offset_are_representable():
    for offset, midpoint in ((95, True), (45, False)):
        result, snap = execute(layout(modules=[box("m", 0, 0, 1000, 2000)],
                                      openings=[opening("door", "south", offset, 810, module_id="m")]))
        assert snap.openings[0].center[0] == offset + 405
        assert ("CreateDoorOnMidpoint" in result.code) == midpoint


def test_door_that_cannot_fit_is_quarantined_instead_of_moved():
    with pytest.raises(ConversionError, match="does not fit"):
        execute(layout(openings=[opening("door", "south", 0, 600, module_id="m")]))


@pytest.mark.parametrize("side,x,y,l,w", [("south", 1100, 200, 1500, 1000),
                                         ("north", 1100, 4200, 1500, 1000),
                                         ("west", 100, 1200, 1500, 1000),
                                         ("east", 4600, 1200, 1500, 1000)])
def test_room_passages_are_rebased_to_the_module_wall(side, x, y, l, w):
    source = layout(rooms=[box("r", x, y, l, w, module_id="m")],
                    openings=[opening("passage", side, 100, 500, room_id="r")])
    _, snap = execute(source)
    hole = snap.openings[0]
    assert hole.host == "module_1"
    assert hole.start == (x - 100 if side in ("north", "south") else y - 200) + 100
    assert hole.width == 500


def test_unsupported_features_remain_in_extras_without_invented_calls():
    source = layout(rooms=[box("r", 1100, 1200, 1500, 1000, module_id="m")], openings=[
        opening("window", "north", 100, 1000, module_id="m", ident="w"),
        opening("passage", "south", 100, 500, room_id="r", ident="p")])
    result, snap = execute(source)
    assert not snap.openings
    assert result.extras["windows"][0]["id"] == "w"
    assert result.extras["unsupported_openings"][0]["id"] == "p"
    assert "Window" not in result.code and "AtCoordinates" not in result.code


def test_spanning_room_cannot_fill_an_empty_gap_in_the_unit_envelope():
    source = layout(modules=[box("a", 0, 0, 3000, 3000), box("b", 4000, 0, 3000, 3000)],
                    rooms=[box("r", 2000, 0, 3000, 1000, module_id=None)])
    with pytest.raises(ConversionError, match="outside its source host"):
        execute(source)


def test_explicit_remainder_uses_union_host_envelope_with_a_module_joint():
    source = layout(modules=[box("a", 0, 0, 2800, 4600), box("b", 2820, 0, 2800, 4600)],
                    rooms=[box("living", 0, 0, 5620, 4600, module_id=None)])
    result, snap = execute(source, room_options={"living": {"remainder": True}})
    assert snap.room("room_1").kind == "remainder"
    assert 'regular: false' in result.code and not result.extras["validation"]["wellformed_warnings"]


def test_name_escaping_uniqueness_and_nonzero_origin():
    source = layout(rooms=[box("r", 100, 200, 6000, 5000, name='m', module_id="m"),
                          box("r2", 2100, 2200, 1000, 1000, name='厨房 | "Kitchen"', module_id="m")])
    result, snap = execute(source)
    assert len({m.name for m in snap.modules} | {r.name for r in snap.rooms}) == 3
    assert "厨房" in snap.rooms[1].name
    assert result.extras["coordinate_translation_mm"] == {"x": -100, "y": -200}


def test_source_is_not_mutated_and_both_variants_pass_dataset_checker():
    source = layout(rooms=[box("r", 100, 200, 1500, 1000, name="Bathroom", module_id="m")],
                    openings=[opening("door", "north", 300, 810, room_id="r")])
    original = copy.deepcopy(source)
    records = make_records(source, "mic_steel_MIC0012025_p001_l01")
    assert source == original
    assert records[0]["id"].endswith("_d1") and records[1]["id"].endswith("_d2")
    assert records[0]["code"] == records[1]["code"]
    assert records[0]["description"] != records[1]["description"]
    assert not records[0]["extras"]["omitted"] and records[1]["extras"]["omitted"]
    assert check(records, None) == ([], [])
    assert records[0]["extras"]["validation"]["drawing_review"] == "pending"


def test_empty_and_partial_datasets_cannot_pass_gold_acceptance():
    assert check([], None)[0] == ["Dataset contains no records"]
    records = make_records(layout(), "draft")
    for record in records:
        record["extras"]["completeness"] = "partial"
    errors, warnings = check(records, None)
    assert len(errors) == 2 and all("partial drawing annotation" in e for e in errors)
    assert warnings == []


def test_curator_keeps_unknowns_and_never_promotes_them_to_gold(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("pydantic")
    import hashlib
    from scripts.curate_mic import curate

    source_pdf = Path("datasets/mic/raw_pdfs/steel_MIC012026_GL.pdf")
    source = layout(rooms=[box("kitchen", None, None, None, None, module_id="m")])
    source["rooms"][0]["basis"] = "unknown"
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    source_file = input_dir / "source.audit.json"
    audit = {"source_pdf": source_pdf.name, "sha256": hashlib.sha256(source_pdf.read_bytes()).hexdigest(),
             "scope": "residential_candidate", "extraction_method": "test_transcription",
             "pages": [{"page": 1, "layouts": [{"geometry": source, "review_status": "approved"}]}]}
    source_file.write_text(json.dumps(audit))
    out = tmp_path / "out"
    summary = curate(input_dir, out)
    assert summary["partial_draft_records"] == 2 and summary["complete_records"] == 0
    drafts = json.loads((out / "drafts_known_geometry.json").read_text())
    assert drafts[0]["extras"]["full_source_geometry"]["rooms"][0]["rectangle"]["length"] is None
    assert check(drafts, None)[0] and json.loads((out / "geometry_reviewed.json").read_text()) == []
    audit["sha256"] = "changed"
    source_file.write_text(json.dumps(audit))
    with pytest.raises(ValueError, match="changed since review"):
        curate(input_dir, out)


def test_remainder_needs_explicit_reviewed_annotation_and_is_ordered_last():
    source = layout(rooms=[box("living", 100, 200, 6000, 5000, module_id="m"),
                          box("bath", 100, 200, 1500, 1000, module_id="m")])
    result, _ = execute(source, room_options={"living": {"remainder": True}})
    assert result.code.index("Room room_2") < result.code.index("Room room_1")
    assert not result.extras["validation"]["wellformed_warnings"]


def test_conversion_detects_geometric_drift_even_when_code_and_coordinate_would_agree(monkeypatch):
    import pipeline.text2mbl as converter
    from framework.sim import Rect

    original = converter.simulate

    def drifted(program):
        snap = original(program)
        r = snap.modules[0].rect
        snap.modules[0].rect = Rect(r.x + 20, r.y, r.length, r.width)
        return snap

    monkeypatch.setattr(converter, "simulate", drifted)
    with pytest.raises(ConversionError, match="changed the source rectangle"):
        convert_layout(layout())


def test_offline_rebuild_keeps_mic_group_provenance_and_rejects_bad_layout(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("pydantic")
    from pipeline.pdf2json import main

    good = layout(rooms=[box("r", 100, 200, 1500, 1000, module_id="m")])
    bad = layout(rooms=[box("r", 100, 200, 10000, 1000, module_id="m")])
    saved = {"source_pdf": "steel_MIC0012025_GL.pdf", "pages": [
        {"page": 1, "drawing_type": "floor_plan", "notes": [],
         "layouts": [{"geometry": good}, {"geometry": bad}]}]}
    path = tmp_path / "saved.audit.json"
    path.write_text(json.dumps(saved))
    out = tmp_path / "out"
    assert main(["--from-extraction", str(path), "--output", str(out)]) == 1
    records = json.loads((out / "unseen.json").read_text())
    assert len(records) == 2 and check(records, None) == ([], [])
    assert all(r["source"]["mic"] == "steel_MIC0012025" for r in records)
    audit = json.loads((out / "steel_MIC0012025_GL.audit.json").read_text())
    assert audit["pages"][0]["layouts"][1]["status"] == "needs_review"


def test_offline_rebuild_preserves_manual_annotations_on_subsequent_runs(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("pydantic")
    from pipeline.pdf2json import main

    source = layout(rooms=[box("living", 100, 200, 6000, 5000, module_id="m"),
                          box("bath", 100, 200, 1500, 1000, module_id="m")])
    saved = {"source_pdf": "steel_MIC0012025_GL.pdf", "pages": [
        {"page": 1, "drawing_type": "floor_plan", "notes": [], "layouts": [
            {"geometry": source, "annotations": {"rooms": {"living": {"remainder": True}}}}]}]}
    path = tmp_path / "saved.audit.json"
    path.write_text(json.dumps(saved))
    for folder in ("first", "second"):
        out = tmp_path / folder
        assert main(["--from-extraction", str(path), "--output", str(out)]) == 0
        records = json.loads((out / "unseen.json").read_text())
        assert check(records, None) == ([], []) and "regular: false" in records[0]["code"]
        path = out / "steel_MIC0012025_GL.audit.json"


@pytest.mark.parametrize("direction,expected", [
    ("south", (0, 0, 6000, 1500)), ("north", (0, 3500, 6000, 1500)),
    ("west", (0, 0, 1500, 5000)), ("east", (4500, 0, 1500, 5000)),
])
def test_dwelling_strips_exclude_balcony_without_changing_physical_module(direction, expected):
    from framework.sim import Rect

    result, snap = execute(layout(), unit_options={"direction": direction, "dimensions": {"m": 1500}})
    assert snap.modules[0].rect == Rect(0, 0, 6000, 5000)
    assert snap.units[0].parts == [Rect(*expected)]
    assert "new List<double>" in result.code
    assert f"the {direction} 1500 mm strip" in result.descriptions["d1"]


@pytest.mark.parametrize("depth", [0, -1, 5001, float("nan"), True])
def test_unit_strip_rejects_invalid_depths(depth):
    with pytest.raises(ConversionError, match="strip depth"):
        convert_layout(layout(), unit_options={"direction": "south", "dimensions": {"m": depth}})


def test_rooms_cannot_occupy_the_excluded_balcony():
    source = layout(rooms=[box("r", 100, 3200, 1000, 1000, module_id="m")])
    with pytest.raises(ConversionError, match="outside the annotated dwelling strips"):
        convert_layout(source, unit_options={"direction": "south", "dimensions": {"m": 2500}})


def test_estimates_need_explicit_opt_in_and_rebuild_cannot_keep_stale_splits(tmp_path):
    from scripts.curate_mic import curate
    import hashlib

    source_pdf = Path("datasets/mic/raw_pdfs/steel_MIC012026_GL.pdf")
    original = layout(rooms=[box("r", 100, 200, 1500, 1000, module_id="m")])
    source = copy.deepcopy(original)
    source["rooms"][0].update(basis="estimated", evidence="Estimated from dimensioned plan proportions")
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "source.audit.json").write_text(json.dumps({
        "source_pdf": source_pdf.name, "sha256": hashlib.sha256(source_pdf.read_bytes()).hexdigest(),
        "scope": "residential_candidate", "extraction_method": "test_transcription",
        "pages": [{"page": 1, "layouts": [
            {"geometry": source, "original_geometry": original, "review_status": "approved_with_estimates"},
            {"geometry": source, "original_geometry": original, "review_status": "approved_with_estimates"}]}]}))
    out = tmp_path / "out"
    summary = curate(input_dir, out, allow_estimates=True)
    assert summary["complete_records"] == 4 and summary["deduplicated_records"] == 2
    unique = json.loads((out / "unseen.json").read_text())
    views = json.loads((out / "all_views.json").read_text())
    assert check(unique, None) == ([], [])
    assert unique[0]["extras"]["original_transcription"] == original
    assert all(r["extras"]["contains_estimates"] for r in unique)
    assert views[2]["extras"]["duplicate_geometry_of"] == unique[0]["id"].rsplit("_", 1)[0]
    summary = curate(input_dir, out, allow_estimates=False)
    assert summary["complete_records"] == 0
    assert json.loads((out / "unseen.json").read_text()) == []
    assert not list((out / "unseen_by_mic").glob("*.json"))


def test_real_estimated_cohort_rebuild_preserves_sources_and_passes_acceptance(tmp_path):
    from scripts.curate_mic import curate

    root = Path("datasets/mic")
    summary = curate(root / "estimated_extractions", tmp_path, allow_estimates=True)
    assert summary["source_pdfs"] == 7 and summary["reviewed_pages"] == 28
    assert summary["complete_records"] == 90 and summary["deduplicated_records"] == 78
    assert summary["residential_views_needing_completion"] == 0
    unique = json.loads((tmp_path / "unseen.json").read_text())
    assert unique == json.loads((root / "extracted/unseen.json").read_text())
    assert check(unique, None) == ([], [])
    assert len({r["source"]["mic"] for r in unique}) == 6
    for path in (root / "estimated_extractions").glob("*.audit.json"):
        estimated = json.loads(path.read_text())
        original = json.loads((root / "manual_extractions" / path.name).read_text())
        for ep, op in zip(estimated["pages"], original["pages"]):
            for e, o in zip(ep.get("layouts", []), op.get("layouts", [])):
                assert e["original_geometry"] == o["geometry"]
                for em, om in zip(e["geometry"]["modules"], o["geometry"]["modules"]):
                    for key, value in om["rectangle"].items():
                        if value is not None:
                            assert em["rectangle"][key] == value
                # Interfaces drawn closed stay closed; rotated openings belong north of service rooms.
                if path.name == "steel_MIC032026_GL.audit.json" and len(e["geometry"]["modules"]) > 1:
                    holes = [a for a in e["geometry"]["openings"] if a["kind"] == "passage"]
                    page, index = ep["page"], ep["layouts"].index(e)
                    if (page in (4, 5) and index == 0) or (page == 6 and index == 1):
                        assert holes == []
                    elif index == 1 or page == 15:
                        assert holes and all(h["offset_mm"] >= 2300 for h in holes)
