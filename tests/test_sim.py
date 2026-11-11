import json
from pathlib import Path

import pytest

from framework.dsl import parse_program
from framework.sim import Rect, compare_items, parse_coordinate_string, simulate, snapshot_items

DATA = Path(__file__).resolve().parents[1] / "datasets" / "text2mbl" / "origin"
KNOWN_BAD_GOLD = {"concrete_43_d1", "concrete_43_d2"}


def run(code: str, quirks=None):
    prog, issues = parse_program(code)
    assert not issues, issues
    return simulate(prog, quirks)


def test_relative_module_alignment():
    snap = run('Module a = new Module("A", initial_point, 5655, 2710);\n'
               'Module b = new Module(name: "B", module: a, direction: "north", length: 4855, width: 2450, alignment: "east", offset_direction: "none", offset: 0);')
    assert snap.module("b").rect == Rect(800, 2710, 4855, 2450)


def test_split_module_and_index_binding():
    snap = run('Module a = new Module("A", initial_point, 1800, 3450);\n'
               'List<Module> parts = Utils.SplitModule(a, "west-east", 0.5);\n'
               'Module top = parts[0];\n'
               'Unit u = new Unit("U", new List<Module> { top });\n'
               'Room k = new Room("K", top, u, true);')
    assert snap.module("a").superseded
    assert snap.module("top").rect == Rect(0, 1725, 1800, 1725)
    assert snap.room("k").module == "top"


def test_unit_direction_faithful_vs_quirk():
    code = ('Module a = new Module("A", initial_point, 2820, 12394);\n'
            'Unit u = new Unit(name: "U", modules: new List<Module> { a }, direction: "north", dimensions: new List<double> { 5414 });')
    assert run(code).unit("u").rect == Rect(0, 6980, 2820, 5414)
    assert run(code, quirks="text2mbl").unit("u").rect == Rect(0, 6980, 2820, 12394)


def test_door_positions_follow_csharp_constants():
    snap = run('Module a = new Module("A", initial_point, 4000, 3000);\n'
               'Utils.CreateDoorForModule(module: a, direction: "south", alignment: "west", offset: 100, set: "none", set_dimension: 0);\n'
               'Utils.CreateDoorOnMidpointForModule(a, "east", "none", 0);')
    door, mid = snap.openings
    assert door.side == "south" and door.fixed == 0 and door.center[0] == pytest.approx(100 + 580)
    assert door.width == pytest.approx(810)
    assert mid.center == (4000, 1500)


def test_hole_interval():
    snap = run('Module a = new Module("A", initial_point, 5655, 2710);\n'
               'Utils.CreateHole(module: a, direction: "north", alignment: "east", offset: 2305, dimension: 850);')
    hole = snap.openings[0]
    assert (hole.fixed, hole.start, hole.end) == (2710, 5655 - 2305 - 850, 5655 - 2305)


def test_failure_skips_dependents_only():
    snap = run('Module a = new Module("A", initial_point, -1, 3000);\n'
               'Module b = new Module("B", initial_point, 1000, 1000);\n'
               'Unit u = new Unit("U", new List<Module> { a });\n'
               'Unit v = new Unit("V", new List<Module> { b });')
    assert snap.failed == ["s1", "s3"] and snap.executed == ["s2", "s4"]
    assert {d.code for d in snap.diagnostics} == {"nonpositive_size", "skipped_dependency"}


def _records():
    for split in ("train", "dev", "test"):
        yield from json.loads((DATA / f"{split}.json").read_text())


@pytest.mark.skipif(not DATA.exists(), reason="Text2MBL data not present")
def test_reproduces_all_gold_coordinates():
    mismatches = []
    for rec in _records():
        prog, issues = parse_program(rec["code"])
        assert not issues, rec["id"]
        snap = simulate(prog, quirks="text2mbl")
        assert snap.ok, rec["id"]
        if compare_items(snapshot_items(snap), parse_coordinate_string(rec["coordinate"])):
            mismatches.append(rec["id"])
    assert set(mismatches) == KNOWN_BAD_GOLD
